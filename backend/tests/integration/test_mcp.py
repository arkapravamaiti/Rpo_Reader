"""Phase 8 integration tests for MCP tool schemas, validation, and stdio JSON-RPC server."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

from repomind.config import get_settings
from repomind.mcp.server import MCPStdioServer
from repomind.mcp.tools import MCPToolRegistry
from repomind.services import RepoMindService


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _setup_repo(tmp_path: Path):
    repo_dir = tmp_path / "mcp_repo"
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
    _write(
        repo_dir / "tests" / "test_billing.py",
        """\
from billing.calculator import calculate_total


def test_calculate_total():
    assert calculate_total(100.0) == 118.0
""",
    )

    settings = get_settings(data_dir=tmp_path / "repomind_data")
    service = RepoMindService(settings)
    repo = service.register_local_repository(repo_dir)
    service.index_repository(repo.id)
    return settings, service, repo_dir, repo.id


def test_all_ten_mcp_tools_and_parity_with_service(tmp_path: Path) -> None:
    _settings, service, repo_dir, repo_id = _setup_repo(tmp_path)
    server = MCPStdioServer(service)

    # 1. MCP Handshake & tool listing
    init_resp = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}
    )
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "repomind-mcp"

    assert server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    tools_resp = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tools_resp is not None
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert tool_names == {
        "get_repository_overview",
        "search_code",
        "get_function_details",
        "get_function_dependencies",
        "get_impact_analysis",
        "get_execution_path",
        "get_related_tests",
        "get_change_context",
        "get_index_status",
        "get_graph_snapshot",
    }

    def _call(req_id: int, name: str, arguments: dict) -> dict:
        resp = server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        assert resp is not None
        assert resp["result"]["isError"] is False
        return resp["result"]["structuredContent"]

    # 2. Invoke all 10 tools and verify output parity with RepoMindService
    overview = _call(3, "get_repository_overview", {"repository_id": repo_id})
    assert overview["repository"]["id"] == repo_id
    assert overview["active_snapshot"]["graph_version"] == 1

    status = _call(4, "get_index_status", {"repository_id": repo_id})
    assert status["index_status"] == "READY"

    search = _call(5, "search_code", {"repository_id": repo_id, "query": "calculate_total"})
    assert search["results"][0]["qualified_name"] == "billing.calculator.calculate_total"

    details = _call(6, "get_function_details", {"symbol_id": "billing.calculator.calculate_total"})
    assert "return apply_tax(price)" in details["source"]
    assert details["snapshot_id"] == status["active_snapshot"]["id"]

    deps = _call(
        7,
        "get_function_dependencies",
        {"symbol_id": "billing.calculator.calculate_total", "direction": "both"},
    )
    assert len(deps["incoming"]) == 2
    assert len(deps["outgoing"]) == 1

    impact = _call(
        8,
        "get_impact_analysis",
        {"symbol_id": "billing.calculator.calculate_total", "max_depth": 3},
    )
    assert impact["snapshot_id"] == status["active_snapshot"]["id"]
    assert impact["index_status"] == "READY"
    assert "1" in impact["levels"] and "2" in impact["levels"] and "3" in impact["levels"]
    assert len(impact["related_tests"]) == 1

    exec_path = _call(
        9,
        "get_execution_path",
        {
            "repository_id": repo_id,
            "start_symbol": "billing.service.create_invoice",
            "target_symbol": "billing.calculator.apply_tax",
        },
    )
    assert [n["qualified_name"] for n in exec_path["paths"][0]] == [
        "billing.service.create_invoice",
        "billing.calculator.calculate_total",
        "billing.calculator.apply_tax",
    ]

    rel_tests = _call(10, "get_related_tests", {"symbol_id": "billing.calculator.calculate_total"})
    assert [t["qualified_name"] for t in rel_tests["tests"]] == ["tests.test_billing.test_calculate_total"]

    graph_snap = _call(11, "get_graph_snapshot", {"repository_id": repo_id, "view": "architecture"})
    assert len(graph_snap["nodes"]) == 3

    # Modify a file, sync, and query get_change_context via MCP
    _write(
        repo_dir / "billing" / "calculator.py",
        """\
def apply_tax(amount: float) -> float:
    return amount * 1.21


def calculate_total(price: float) -> float:
    return apply_tax(price)
""",
    )
    service.sync_repository_changes(repo_id)
    chg_ctx = _call(
        12,
        "get_change_context",
        {"repository_id": repo_id, "changed_paths": ["billing/calculator.py"]},
    )
    assert {s["qualified_name"] for s in chg_ctx["changed_symbols"]} == {
        "billing.calculator.apply_tax",
        "billing.calculator.calculate_total",
    }

    # Invalid arguments return structured tool error without crashing server
    bad_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {"name": "search_code", "arguments": {"repository_id": ""}},
        }
    )
    assert bad_resp is not None
    assert bad_resp["result"]["isError"] is True
    assert bad_resp["result"]["structuredContent"]["error_code"] == "INVALID_TOOL_ARGUMENTS"


def test_mcp_stdio_subprocess_roundtrip(tmp_path: Path) -> None:
    settings, _service, _repo_dir, repo_id = _setup_repo(tmp_path)

    requests_jsonl = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_index_status", "arguments": {"repository_id": repo_id}}}),
        ]
    ) + "\n"

    env = os.environ.copy()
    env["REPOMIND_DATA_DIR"] = str(settings.data_dir)
    completed = subprocess.run(
        [sys.executable, "-m", "repomind.mcp.server"],
        input=requests_jsonl,
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
        check=True,
    )
    lines = [json.loads(line) for line in completed.stdout.splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["result"]["serverInfo"]["name"] == "repomind-mcp"
    assert lines[1]["result"]["structuredContent"]["index_status"] == "READY"
