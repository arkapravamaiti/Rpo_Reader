"""Direct unit tests covering prioritized hotspots, edge cases, and invalid inputs."""

from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path

import pytest

from repomind.changes.incremental_indexer import IncrementalIndexer
from repomind.changes.synchronizer import GraphSynchronizer
from repomind.config import get_settings
from repomind.contracts import (
    EvaluationRunRecord,
    ExtractedCall,
    ExtractedSymbol,
    IndexStatus,
    ParsedFileResult,
    ParseStatus,
    RelationshipType,
    RepositoryOverview,
    RepositoryRecord,
    ResolutionType,
    SymbolType,
    UnresolvedBreakdown,
)
from repomind.exceptions import RepoMindError, RepositoryNotFoundError
from repomind.graph.resolver import DependencyResolver
from repomind.ingestion.repository import _build_repository_id
from repomind.mcp.tools import MCPToolRegistry
from repomind.parser.symbol_extractor import _build_function_signature, _compute_symbol_hash
from repomind.rag.assistant import RepoHealthAuditEngine
from repomind.services import RepoMindService


def test_build_repository_id_slugifies_and_disambiguates(tmp_path: Path) -> None:
    p1 = tmp_path / "My App!!"
    p2 = tmp_path / "other" / "My App!!"
    id1 = _build_repository_id("My App!!", p1)
    id2 = _build_repository_id("My App!!", p2)
    empty_id = _build_repository_id("!!!", p1)

    assert id1.startswith("my-app-")
    assert id1 != id2
    assert empty_id.startswith("repo-")


def test_build_function_signature_all_parameter_kinds_and_async() -> None:
    src = (
        "async def compute(a: int, /, b: str = 'x', *args: float, flag: bool = True, **kw: object) -> list[int]:\n"
        "    return [a]\n"
    )
    fn_node = ast.parse(src).body[0]
    assert isinstance(fn_node, ast.AsyncFunctionDef)
    sig = _build_function_signature(fn_node)

    assert sig.startswith("async def compute(")
    assert "a: int, /" in sig
    assert "b: str = 'x'" in sig
    assert "*args: float" in sig
    assert "flag: bool = True" in sig
    assert "**kw: object" in sig
    assert sig.endswith("-> list[int]")


def test_compute_symbol_hash_sensitive_to_decorators_and_body() -> None:
    lines = ["@dec1", "def f(x):", "    return x + 1"]
    h1 = _compute_symbol_hash(lines, 2, 3, ["@dec1"])
    h2 = _compute_symbol_hash(lines, 2, 3, ["@dec2"])
    h3 = _compute_symbol_hash(["@dec1", "def f(x):", "    return x + 2"], 2, 3, ["@dec1"])

    assert h1.startswith("sha256:")
    assert h1 != h2
    assert h1 != h3


def test_incremental_indexer_cache_dir_and_key(tmp_path: Path) -> None:
    settings = get_settings(data_dir=tmp_path / "data", gemini_api_key=None)
    indexer = IncrementalIndexer(settings)
    cache_dir = indexer._cache_dir("demo-repo")

    assert cache_dir.is_dir()
    k1 = indexer._cache_key("pkg/mod.py", "sha256:" + "a" * 64)
    k2 = indexer._cache_key("pkg/mod.py", "sha256:" + "a" * 64)
    k3 = indexer._cache_key("pkg/other.py", "sha256:" + "a" * 64)

    assert k1 == k2
    assert len(k1) == 32
    assert k1 != k3


def test_repomind_service_and_synchronizer_init_and_errors(tmp_path: Path) -> None:
    settings = get_settings(data_dir=tmp_path / "data", gemini_api_key=None)
    service = RepoMindService(settings)
    synchronizer = GraphSynchronizer(settings)

    assert service.settings == settings
    assert synchronizer.settings == settings

    with pytest.raises(RepositoryNotFoundError):
        service.get_repository("nonexistent-repo-id")
    with pytest.raises(RepositoryNotFoundError):
        synchronizer.synchronize("nonexistent-repo-id")


def test_dependency_resolver_handles_duplicate_line_calls_uniquely() -> None:
    mod_name = "app.main"
    sym_fn = ExtractedSymbol(
        id="sym-fn",
        file_path="app/main.py",
        qualified_name="app.main.helper",
        name="helper",
        symbol_type=SymbolType.FUNCTION,
        start_line=1,
        end_line=2,
        content_hash="sha256:" + "1" * 64,
    )
    sym_caller = ExtractedSymbol(
        id="sym-caller",
        file_path="app/main.py",
        qualified_name="app.main.run",
        name="run",
        symbol_type=SymbolType.FUNCTION,
        start_line=5,
        end_line=6,
        content_hash="sha256:" + "2" * 64,
    )
    # Two calls to helper on the exact same line must produce distinct edge IDs
    calls = [
        ExtractedCall(
            file_path="app/main.py",
            caller_qualified_name="app.main.run",
            callee_expression="helper",
            receiver=None,
            callee_name="helper",
            line=6,
            end_line=6,
            col_offset=11,
        ),
        ExtractedCall(
            file_path="app/main.py",
            caller_qualified_name="app.main.run",
            callee_expression="helper",
            receiver=None,
            callee_name="helper",
            line=6,
            end_line=6,
            col_offset=20,
        ),
    ]
    parsed = ParsedFileResult(
        file_path="app/main.py",
        module_name=mod_name,
        content_hash="sha256:" + "3" * 64,
        parse_status=ParseStatus.PARSED,
        symbols=[sym_fn, sym_caller],
        imports=[],
        calls=calls,
    )

    graph = DependencyResolver().resolve([parsed], repository_id="r1")
    call_edges = [
        e for e in graph.edges
        if e.relationship == RelationshipType.CALLS and e.resolution == ResolutionType.RESOLVED
    ]
    assert len(call_edges) == 2
    assert len({e.id for e in call_edges}) == 2


def test_mcp_tool_registry_specs_and_invalid_input_error(tmp_path: Path) -> None:
    settings = get_settings(data_dir=tmp_path / "data", gemini_api_key=None)
    registry = MCPToolRegistry(RepoMindService(settings))
    tools = registry.list_tools()

    assert len(tools) == 10
    with pytest.raises(RepoMindError) as exc_info:
        registry.call_tool("search_code", {"repository_id": "", "query": ""})
    assert exc_info.value.code == "INVALID_TOOL_ARGUMENTS"


def test_metric_recommendations_and_marker_scanner_ignore_string_literals() -> None:
    overview = RepositoryOverview(
        repository=RepositoryRecord(
            id="r1",
            name="demo",
            root_path="/tmp/demo",
            index_status=IndexStatus.READY,
        ),
        file_count=3,
        python_file_count=3,
    )
    ub = UnresolvedBreakdown(
        total_unresolved_calls=12,
        builtin_or_stdlib_calls=8,
        dynamic_or_attribute_calls=4,
        top_unresolved_expressions=[("client.post", 4)],
    )
    eval_run = EvaluationRunRecord(
        id="eval-1",
        repository_id="r1",
        snapshot_id="snap-1",
        created_at=datetime.now(timezone.utc),
        metrics={
            "graph_metrics": {"edge_precision": 0.85, "edge_recall": 0.90, "impact_precision": 0.8},
            "retrieval_metrics": {"precision_at_5": 0.2, "recall_at_5": 1.0},
            "operational_metrics": {"avg_query_ms": 125.0},
        },
    )

    recs_no_eval = RepoHealthAuditEngine._build_metric_recommendations(
        overview=overview,
        unresolved_breakdown=ub,
        latest_eval=None,
    )
    assert any(r.title == "No benchmark run recorded yet" for r in recs_no_eval)

    recs_with_eval = RepoHealthAuditEngine._build_metric_recommendations(
        overview=overview,
        unresolved_breakdown=ub,
        latest_eval=eval_run,
    )
    titles = " ".join(r.title for r in recs_with_eval)
    assert "Edge Precision / Recall" in titles
    assert "Impact Precision" in titles
    assert "Avg Query Latency" in titles

    sample = (
        'from abc import abstractmethod\n'
        'DOC = "# TODO: string literal should not trigger"\n'
        'CHECK = "raise NotImplementedError"\n'
        'class Base:\n'
        '    @abstractmethod\n'
        '    def iface(self):\n'
        '        raise NotImplementedError\n'
        'def real_stub():\n'
        '    # TODO: wire real call\n'
        '    raise NotImplementedError("missing")\n'
    )
    markers = RepoHealthAuditEngine._scan_file_markers("mod.py", sample)
    assert len(markers) == 2
    assert any("TODO marker in mod.py:9" == m.title for m in markers)
    assert any("Unimplemented stub in mod.py:10" == m.title for m in markers)
