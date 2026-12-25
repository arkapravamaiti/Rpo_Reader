"""Integration tests for RepoMindService and FastAPI endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from repomind.api.app import create_app
from repomind.config import get_settings


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _create_sample_repo(base: Path) -> Path:
    repo = base / "sample_service"
    _write(
        repo / "billing" / "calculator.py",
        """\
def apply_tax(amount: float) -> float:
    return amount * 1.18


def calculate_total(price: float) -> float:
    return apply_tax(price)
""",
    )
    _write(
        repo / "billing" / "service.py",
        """\
from billing.calculator import calculate_total


class InvoiceService:
    def create_invoice(self, price: float) -> float:
        return calculate_total(price)
""",
    )
    _write(
        repo / "tests" / "test_billing.py",
        """\
from billing.calculator import calculate_total


def test_calculate_total():
    assert calculate_total(100.0) == 118.0
""",
    )
    return repo


def test_full_api_workflow_and_error_contracts(tmp_path: Path) -> None:
    repo_dir = _create_sample_repo(tmp_path)
    settings = get_settings(data_dir=tmp_path / "repomind_data")
    app = create_app(settings)
    client = TestClient(app)

    # 1. Health endpoint
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # 2. Invalid path returns consistent ErrorResponse envelope
    bad_reg = client.post("/api/repositories", json={"path": str(tmp_path / "missing")})
    assert bad_reg.status_code == 400
    assert bad_reg.json()["error_code"] == "INVALID_REPOSITORY_PATH"

    # 3. Register valid repository
    reg = client.post("/api/repositories", json={"path": str(repo_dir)})
    assert reg.status_code == 201
    repo_id = reg.json()["id"]

    listed = client.get("/api/repositories")
    assert listed.status_code == 200
    assert [r["id"] for r in listed.json()] == [repo_id]

    # 4. Trigger indexing (background task runs inside TestClient context)
    idx_resp = client.post(f"/api/repositories/{repo_id}/index")
    assert idx_resp.status_code == 202

    status_resp = client.get(f"/api/repositories/{repo_id}/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["index_status"] == "READY"
    assert status_data["active_snapshot"]["graph_version"] == 1
    assert status_data["file_count"] == 3
    assert status_data["symbol_count"] == 5

    # Unchanged re-index reuses active snapshot without creating v2
    sync_resp = client.post(f"/api/repositories/{repo_id}/index?sync=true")
    assert sync_resp.status_code == 202
    assert sync_resp.json()["snapshot_id"] == status_data["active_snapshot"]["id"]

    # 5. Overview & File Tree
    overview = client.get(f"/api/repositories/{repo_id}")
    assert overview.status_code == 200
    assert overview.json()["python_file_count"] == 3
    assert sorted(overview.json()["modules"]) == [
        "billing.calculator",
        "billing.service",
        "tests.test_billing",
    ]

    tree = client.get(f"/api/repositories/{repo_id}/tree")
    assert tree.status_code == 200
    assert [n["name"] for n in tree.json()] == ["billing", "tests"]

    # 6. Architecture Graph, Module Details, Symbols, Suggestions & Full Graph
    arch = client.get(f"/api/repositories/{repo_id}/graph?view=architecture")
    assert arch.status_code == 200
    arch_data = arch.json()
    assert len(arch_data["nodes"]) == 3
    assert len(arch_data["edges"]) == 2

    mod_details = client.get(
        f"/api/repositories/{repo_id}/module-details",
        params={"module_id": "mod:billing.calculator"},
    )
    assert mod_details.status_code == 200
    mod_json = mod_details.json()
    assert {s["name"] for s in mod_json["symbols"]} == {"apply_tax", "calculate_total"}
    assert {m["qualified_name"] for m in mod_json["imported_by"]} == {
        "billing.service",
        "tests.test_billing",
    }

    symbols_resp = client.get(f"/api/repositories/{repo_id}/symbols")
    assert symbols_resp.status_code == 200
    assert len(symbols_resp.json()) == 5

    sugg_resp = client.get(f"/api/repositories/{repo_id}/suggestions")
    assert sugg_resp.status_code == 200
    assert len(sugg_resp.json()) >= 1

    full_graph = client.get(f"/api/repositories/{repo_id}/graph?view=full")
    assert full_graph.status_code == 200
    calc_node = next(
        n for n in full_graph.json()["nodes"] if n["qualified_name"] == "billing.calculator.calculate_total"
    )
    calc_id = calc_node["id"]

    # 7. Symbol details, dependencies, impact, tests, execution paths, and source viewer
    sym_details = client.get(f"/api/symbols/{calc_id}?repository_id={repo_id}")
    assert sym_details.status_code == 200
    assert "apply_tax(price)" in sym_details.json()["source"]

    deps = client.get(f"/api/symbols/{calc_id}/dependencies")
    assert deps.status_code == 200
    assert len(deps.json()["incoming"]) == 2  # InvoiceService.create_invoice + test_calculate_total
    assert len(deps.json()["outgoing"]) == 1  # apply_tax

    impact = client.get(f"/api/symbols/{calc_id}/impact?max_depth=2")
    assert impact.status_code == 200
    assert len(impact.json()["related_tests"]) == 1
    assert impact.json()["related_tests"][0]["qualified_name"] == "tests.test_billing.test_calculate_total"

    tests_resp = client.get(f"/api/symbols/{calc_id}/tests?repository_id={repo_id}")
    assert tests_resp.status_code == 200
    assert [t["qualified_name"] for t in tests_resp.json()] == ["tests.test_billing.test_calculate_total"]

    create_node = next(
        n for n in full_graph.json()["nodes"] if n["qualified_name"] == "billing.service.InvoiceService.create_invoice"
    )
    paths = client.get(
        f"/api/repositories/{repo_id}/paths",
        params={"start": create_node["id"], "target": "billing.calculator.apply_tax"},
    )
    assert paths.status_code == 200
    assert len(paths.json()["paths"]) == 1
    assert [n["qualified_name"] for n in paths.json()["paths"][0]] == [
        "billing.service.InvoiceService.create_invoice",
        "billing.calculator.calculate_total",
        "billing.calculator.apply_tax",
    ]

    src_resp = client.get(
        f"/api/repositories/{repo_id}/source",
        params={"file_path": "billing/calculator.py", "start_line": 5, "end_line": 6},
    )
    assert src_resp.status_code == 200
    assert "def calculate_total" in src_resp.json()["content"]

    # Path traversal in source viewer is blocked with 403
    traversal = client.get(
        f"/api/repositories/{repo_id}/source",
        params={"file_path": "../../etc/passwd"},
    )
    assert traversal.status_code == 403
    assert traversal.json()["error_code"] == "PATH_TRAVERSAL"

    # 8. Search endpoint
    search = client.post(
        "/api/search",
        json={"repository_id": repo_id, "query": "calculate_total", "limit": 5},
    )
    assert search.status_code == 200
    search_data = search.json()
    assert search_data["results"][0]["qualified_name"] == "billing.calculator.calculate_total"
    assert search_data["evidence_pack"]["snapshot_id"] == status_data["active_snapshot"]["id"]

    # 9. Changes & Evaluation endpoints
    changes = client.get(f"/api/repositories/{repo_id}/changes")
    assert changes.status_code == 200
    assert changes.json() == []

    eval_run = client.post("/api/evaluation/run", json={"repository_id": repo_id})
    assert eval_run.status_code == 200
    assert eval_run.json()["metrics"]["file_count"] == 3

    eval_runs = client.get(f"/api/evaluation/runs?repository_id={repo_id}")
    assert eval_runs.status_code == 200
    assert len(eval_runs.json()) == 1

    # 10. Snapshots, compare, and activity endpoints (Phase 2/3)
    snaps_resp = client.get(f"/api/repositories/{repo_id}/snapshots")
    assert snaps_resp.status_code == 200
    snaps = snaps_resp.json()
    assert len(snaps) == 1
    snap_id = snaps[0]["id"]

    cmp_resp = client.get(
        f"/api/repositories/{repo_id}/snapshots/compare",
        params={"from_snapshot": snap_id, "to_snapshot": snap_id},
    )
    assert cmp_resp.status_code == 200
    cmp_data = cmp_resp.json()
    assert cmp_data["added_nodes"] == []
    assert cmp_data["removed_nodes"] == []
    assert cmp_data["from_node_count"] == cmp_data["to_node_count"]

    activity_resp = client.get(f"/api/repositories/{repo_id}/activity?limit=20")
    assert activity_resp.status_code == 200
    ev_types = {e["event_type"] for e in activity_resp.json()}
    assert "import" in ev_types
    assert "snapshot" in ev_types
    assert "evaluation" in ev_types


def test_full_graph_snapshot_prioritizes_connected_internal_nodes(tmp_path: Path) -> None:
    repo = tmp_path / "ext_heavy_repo"
    _write(
        repo / "app" / "core.py",
        """\
import json
import os
import sys
import pathlib
import collections
import itertools
import functools
import datetime


def helper(value: str) -> str:
    return json.dumps({"v": value, "cwd": os.getcwd(), "py": sys.version})


def entry(value: str) -> str:
    return helper(value)
""",
    )
    settings = get_settings(data_dir=tmp_path / "repomind_data")
    app = create_app(settings)
    client = TestClient(app)

    reg = client.post("/api/repositories", json={"path": str(repo)})
    assert reg.status_code == 201
    repo_id = reg.json()["id"]
    idx = client.post(f"/api/repositories/{repo_id}/index")
    assert idx.status_code == 202

    # Tight max_nodes must return connected internal nodes and edges rather than
    # alphabetically leading disconnected ext:* nodes.
    resp = client.get(
        f"/api/repositories/{repo_id}/graph",
        params={"view": "full", "max_nodes": 3, "include_unresolved": "true"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["nodes"]) == 3
    assert all(n["node_kind"] != "external" for n in data["nodes"])
    assert len(data["edges"]) >= 1


def test_text_search_and_snapshot_source_diff(tmp_path: Path) -> None:
    repo = tmp_path / "search_diff_repo"
    _write(
        repo / "pkg" / "math_ops.py",
        """\
def add_values(a: int, b: int) -> int:
    \"\"\"Add two integers.\"\"\"
    return a + b
""",
    )
    _write(repo / ".env", "API_KEY=super_secret_token_should_never_leak\n")

    settings = get_settings(data_dir=tmp_path / "repomind_data")
    app = create_app(settings)
    client = TestClient(app)

    reg = client.post("/api/repositories", json={"path": str(repo)})
    assert reg.status_code == 201
    repo_id = reg.json()["id"]
    idx = client.post(f"/api/repositories/{repo_id}/index")
    assert idx.status_code == 202

    # Exact text search finds Python code and skips .env secrets
    hit_resp = client.get(f"/api/repositories/{repo_id}/text-search", params={"q": "Add two integers"})
    assert hit_resp.status_code == 200
    hit_data = hit_resp.json()
    assert hit_data["total_matches"] == 1
    assert hit_data["matches"][0]["file_path"] == "pkg/math_ops.py"
    assert hit_data["matches"][0]["symbol_name"] == "pkg.math_ops.add_values"

    secret_resp = client.get(f"/api/repositories/{repo_id}/text-search", params={"q": "super_secret_token"})
    assert secret_resp.status_code == 200
    assert secret_resp.json()["total_matches"] == 0

    # Snapshot source diff across same snapshot returns clean 0-line diff
    snaps = client.get(f"/api/repositories/{repo_id}/snapshots").json()
    snap_id = snaps[0]["id"]
    diff_resp = client.get(
        f"/api/repositories/{repo_id}/snapshots/source-diff",
        params={
            "from_snapshot": snap_id,
            "to_snapshot": snap_id,
            "file_path": "pkg/math_ops.py",
        },
    )
    assert diff_resp.status_code == 200
    diff = diff_resp.json()
    assert diff["baseline_available"] is True
    assert diff["target_available"] is True
    assert diff["added_lines"] == 0
    assert diff["removed_lines"] == 0
