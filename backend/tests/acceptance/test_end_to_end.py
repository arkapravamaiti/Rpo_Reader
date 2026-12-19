"""Phase 11 End-to-End Acceptance Scenario validating external coding agent workflow."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from repomind.api.app import create_app
from repomind.config import get_settings
from repomind.evaluation.benchmark import BenchmarkRunner
from repomind.mcp.server import MCPStdioServer
from repomind.services import RepoMindService


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _file_hashes(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*.py"))
    }


def test_phase11_end_to_end_external_agent_workflow(tmp_path: Path) -> None:
    """Validate all 10 steps of the Phase 11 End-to-End Acceptance Scenario."""
    repo_dir = tmp_path / "billing_app"
    _write(
        repo_dir / "billing" / "calculator.py",
        """\
def apply_tax(amount: float) -> float:
    return amount * 1.10  # Bug: should be 1.18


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
    _write(
        repo_dir / "tests" / "test_billing.py",
        """\
from billing.calculator import calculate_total


def test_calculate_total():
    assert round(calculate_total(100.0), 2) == 118.0
""",
    )

    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "dev@example.com"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Dev"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial buggy billing"], cwd=str(repo_dir), check=True, capture_output=True)

    settings = get_settings(data_dir=tmp_path / "repomind_data")
    app = create_app(settings)
    client = TestClient(app)
    service: RepoMindService = app.state.service
    mcp = MCPStdioServer(service)

    # 1 & 2. Register and index repository
    reg_resp = client.post("/api/repositories", json={"path": str(repo_dir)})
    assert reg_resp.status_code == 201
    repo_id = reg_resp.json()["id"]

    hashes_before = _file_hashes(repo_dir)
    idx_resp = client.post(f"/api/repositories/{repo_id}/index?sync=true")
    assert idx_resp.status_code == 202
    snap_v1 = idx_resp.json()["snapshot_id"]
    # RepoMind never modifies repository files
    assert _file_hashes(repo_dir) == hashes_before

    # 3, 4 & 5. External coding agent connects via MCP and retrieves context for the bug report
    def _mcp_call(req_id: int, tool: str, args: dict) -> dict:
        resp = mcp.handle_message(
            {"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": tool, "arguments": args}}
        )
        assert resp is not None and resp["result"]["isError"] is False
        return resp["result"]["structuredContent"]

    search_ctx = _mcp_call(1, "search_code", {"repository_id": repo_id, "query": "calculate_total"})
    assert search_ctx["results"][0]["qualified_name"] == "billing.calculator.calculate_total"

    impact_ctx = _mcp_call(2, "get_impact_analysis", {"symbol_id": "billing.calculator.apply_tax", "max_depth": 3})
    assert impact_ctx["snapshot_id"] == snap_v1
    assert {n["qualified_name"] for n in impact_ctx["levels"]["1"]} == {"billing.calculator.calculate_total"}
    assert {n["qualified_name"] for n in impact_ctx["levels"]["2"]} == {
        "billing.service.create_invoice",
        "tests.test_billing.test_calculate_total",
    }

    tests_ctx = _mcp_call(3, "get_related_tests", {"symbol_id": "billing.calculator.calculate_total"})
    assert [t["qualified_name"] for t in tests_ctx["tests"]] == ["tests.test_billing.test_calculate_total"]

    # 6. External coding agent modifies the code independently (adds round_currency helper & fixes 1.18)
    _write(
        repo_dir / "billing" / "calculator.py",
        """\
def round_currency(value: float) -> float:
    return round(value, 2)


def apply_tax(amount: float) -> float:
    return round_currency(amount * 1.18)


def calculate_total(price: float) -> float:
    return apply_tax(price)
""",
    )

    # 7 & 8. RepoMind detects modifications and activates updated snapshot v2
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync")
    assert sync_resp.status_code == 200
    sync_data = sync_resp.json()
    snap_v2 = sync_data["new_snapshot_id"]
    assert snap_v2 != snap_v1
    assert sync_data["reparsed_files"] == ["billing/calculator.py"]

    # 9. Dashboard endpoints reflect actual saved code, changed symbols, and new call graph edges
    chg_ctx = client.get(f"/api/repositories/{repo_id}/change-context")
    assert chg_ctx.status_code == 200
    changed_qnames = {s["qualified_name"] for s in chg_ctx.json()["changed_symbols"]}
    assert "billing.calculator.apply_tax" in changed_qnames
    assert "billing.calculator.round_currency" in changed_qnames

    apply_tax_deps = _mcp_call(4, "get_function_dependencies", {"symbol_id": "billing.calculator.apply_tax"})
    assert apply_tax_deps["snapshot_id"] == snap_v2
    assert any(
        n["qualified_name"] == "billing.calculator.round_currency"
        for n in apply_tax_deps["neighbors"]
    )

    # 10. Compare against clean full re-index and run evaluation benchmark
    clean_service = RepoMindService(get_settings(data_dir=tmp_path / "clean_data"))
    clean_repo = clean_service.register_local_repository(repo_dir)
    clean_service.index_repository(clean_repo.id, force=True)

    inc_full = client.get(f"/api/repositories/{repo_id}/graph?view=full").json()
    clean_full = clean_service.get_graph_snapshot(clean_repo.id, include_unresolved=False).model_dump(mode="json")
    assert {n["qualified_name"] for n in inc_full["nodes"]} == {n["qualified_name"] for n in clean_full["nodes"]}

    eval_resp = client.post("/api/evaluation/run", json={"repository_id": repo_id})
    assert eval_resp.status_code == 200
    eval_metrics = eval_resp.json()["metrics"]
    assert eval_metrics["graph_metrics"]["edge_precision"] == 1.0
    assert eval_metrics["graph_metrics"]["edge_recall"] == 1.0
    assert eval_metrics["retrieval_metrics"]["recall_at_5"] == 1.0

    report = BenchmarkRunner(service).run(repo_id, persist=False)
    assert report.citation_metrics.citation_accuracy == 1.0
