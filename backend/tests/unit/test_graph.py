"""Phase 4 unit and golden-graph precision/recall tests for dependency resolution and traversal."""

from __future__ import annotations

from pathlib import Path

from repomind.config import get_settings
from repomind.contracts import RelationshipType, ResolutionType
from repomind.graph.builder import GraphBuilder
from repomind.graph.impact import ImpactAnalyzer
from repomind.graph.resolver import DependencyResolver
from repomind.graph.serializer import GraphSerializer
from repomind.graph.traversal import GraphTraversal
from repomind.ingestion.scanner import RepositoryScanner
from repomind.parser.python_parser import PythonParser


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_golden_fixture_graph_precision_recall_and_unresolved_calls(tmp_path: Path) -> None:
    repo = tmp_path / "billing_repo"
    _write(repo / "billing" / "__init__.py", "")
    _write(
        repo / "billing" / "base.py",
        """\
class BaseService:
    def validate(self, amount: float) -> bool:
        return amount > 0
""",
    )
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
from .base import BaseService
from .calculator import calculate_total as calc_total


class InvoiceService(BaseService):
    def create_invoice(self, price: float) -> float:
        if self.validate(price):
            return calc_total(price)
        return 0.0

    def dispatch_dynamic(self, hook_name: str) -> None:
        getattr(self, hook_name)()
""",
    )
    _write(
        repo / "billing" / "api.py",
        """\
import billing.calculator as calc_mod
from billing.service import InvoiceService


def handle_create_invoice(price: float) -> float:
    return InvoiceService.create_invoice(None, price)


def preview_invoice(price: float) -> float:
    return calc_mod.calculate_total(price)
""",
    )
    _write(
        repo / "tests" / "test_billing.py",
        """\
from billing.calculator import calculate_total


def test_calculate_total():
    assert calculate_total(100.0) > 100.0


def test_apply_tax_by_name_only_no_call():
    # Naming similarity alone must NOT create a TESTS edge to apply_tax
    assert True
""",
    )

    settings = get_settings(data_dir=tmp_path / "data")
    inventory = RepositoryScanner(settings).scan("billing-repo", repo)
    parsed = PythonParser().parse_repository_files(
        repo,
        inventory.eligible_files,
        repository_id="billing-repo",
    )

    resolved = DependencyResolver().resolve(parsed, repository_id="billing-repo")
    graph = GraphBuilder().build(resolved)

    qname_by_id = {node.id: node.qualified_name for node in resolved.nodes}

    # Verify expected resolved CALLS edges with exact precision and recall = 1.0
    actual_resolved_calls = {
        (qname_by_id[e.source_id], qname_by_id[e.target_id])
        for e in resolved.edges
        if e.relationship == RelationshipType.CALLS and e.resolution == ResolutionType.RESOLVED
    }
    expected_resolved_calls = {
        ("billing.calculator.calculate_total", "billing.calculator.apply_tax"),
        ("billing.service.InvoiceService.create_invoice", "billing.base.BaseService.validate"),
        ("billing.service.InvoiceService.create_invoice", "billing.calculator.calculate_total"),
        ("billing.api.handle_create_invoice", "billing.service.InvoiceService.create_invoice"),
        ("billing.api.preview_invoice", "billing.calculator.calculate_total"),
        ("tests.test_billing.test_calculate_total", "billing.calculator.calculate_total"),
    }

    true_positives = len(actual_resolved_calls & expected_resolved_calls)
    false_positives = len(actual_resolved_calls - expected_resolved_calls)
    precision = true_positives / len(actual_resolved_calls)
    recall = true_positives / len(expected_resolved_calls)

    assert precision == 1.0
    assert recall == 1.0
    assert false_positives == 0

    # Verify INHERITS edge
    inherits = {
        (qname_by_id[e.source_id], qname_by_id[e.target_id])
        for e in resolved.edges
        if e.relationship == RelationshipType.INHERITS and e.resolution == ResolutionType.RESOLVED
    }
    assert inherits == {("billing.service.InvoiceService", "billing.base.BaseService")}

    # Verify TESTS edge only exists where actual call evidence is present
    tests_edges = {
        (qname_by_id[e.source_id], qname_by_id[e.target_id])
        for e in resolved.edges
        if e.relationship == RelationshipType.TESTS and e.resolution == ResolutionType.RESOLVED
    }
    assert tests_edges == {
        ("tests.test_billing.test_calculate_total", "billing.calculator.calculate_total"),
    }

    # Verify dynamic call getattr(self, hook_name)() is explicitly marked UNRESOLVED (plus getattr call)
    unresolved_calls = [
        e
        for e in resolved.edges
        if e.relationship == RelationshipType.CALLS and e.resolution == ResolutionType.UNRESOLVED
    ]
    assert len(unresolved_calls) >= 2
    assert any(e.expression == "getattr(self, hook_name)" and e.evidence_line == 12 for e in unresolved_calls)

    # Every resolved edge must carry source evidence
    for edge in resolved.edges:
        assert edge.evidence_file_path is not None
        assert edge.evidence_line is not None
        assert graph.has_node(edge.source_id)
        assert graph.has_node(edge.target_id)


def test_traversal_levels_execution_paths_impact_and_architecture_projection() -> None:
    parser = PythonParser()
    parsed = [
        parser.parse_source(
            """\
from svc import step_b

def step_a():
    return step_b()
""",
            file_path="entry.py",
            repository_id="r1",
        ),
        parser.parse_source(
            """\
from core import step_d

def step_b():
    return step_c()

def step_c():
    return step_d()
""",
            file_path="svc.py",
            repository_id="r1",
        ),
        parser.parse_source(
            """\
def step_d():
    return 1
""",
            file_path="core.py",
            repository_id="r1",
        ),
        parser.parse_source(
            """\
from svc import step_c

def test_step_c():
    assert step_c() == 1
""",
            file_path="tests/test_svc.py",
            repository_id="r1",
        ),
    ]

    resolved = DependencyResolver().resolve(parsed, repository_id="r1")
    graph = GraphBuilder().build(resolved)
    id_by_qname = {n.qualified_name: n.id for n in resolved.nodes}

    # Section 7 Algorithm 2 check: A -> B -> C -> D, traversing from C (excluding test edges unless TESTS requested)
    traversal = GraphTraversal()
    levels, _ = traversal.traverse_levels(
        graph,
        id_by_qname["svc.step_c"],
        max_depth=3,
        direction="both",
        relationship_types=(RelationshipType.CALLS,),
    )
    assert {n.qualified_name for n in levels[1]} == {
        "svc.step_b",
        "core.step_d",
        "tests.test_svc.test_step_c",
    }
    assert {n.qualified_name for n in levels[2]} == {"entry.step_a"}
    assert levels[3] == []

    # Directed execution path from step_a -> step_d
    paths = traversal.find_execution_paths(
        graph,
        id_by_qname["entry.step_a"],
        id_by_qname["core.step_d"],
    )
    assert [[n.qualified_name for n in p] for p in paths] == [
        ["entry.step_a", "svc.step_b", "svc.step_c", "core.step_d"]
    ]

    # Impact analysis on step_d finds callers + related tests on upstream nodes
    impact = ImpactAnalyzer(traversal).analyze(
        graph,
        id_by_qname["core.step_d"],
        max_depth=3,
        direction="incoming",
    )
    assert {n.qualified_name for n in impact.levels[1]} == {"svc.step_c"}
    assert {n.qualified_name for n in impact.levels[2]} == {"svc.step_b", "tests.test_svc.test_step_c"}
    assert {n.qualified_name for n in impact.levels[3]} == {"entry.step_a"}
    assert [t.qualified_name for t in impact.related_tests] == ["tests.test_svc.test_step_c"]

    # Architecture graph projection produces module-to-module IMPORTS edges
    arch = GraphSerializer(traversal).project_architecture_graph(graph)
    arch_qnames = {n.id: n.qualified_name for n in arch.nodes}
    arch_edges = {(arch_qnames[e.source_id], arch_qnames[e.target_id]) for e in arch.edges}
    assert ("entry", "svc") in arch_edges
    assert ("svc", "core") in arch_edges
    assert ("tests.test_svc", "svc") in arch_edges


def test_super_attribute_param_di_resolution_and_cycle_safety() -> None:
    parser = PythonParser()
    parsed = [
        parser.parse_source(
            """\
import json

class Store:
    def save(self, val: str) -> str:
        return json.dumps({"v": val})
""",
            file_path="store.py",
            repository_id="r1",
        ),
        parser.parse_source(
            """\
from store import Store

class BaseRunner:
    def run(self) -> str:
        return "base"

class ChildRunner(BaseRunner):
    def __init__(self, store: Store) -> None:
        self.store = store

    def run(self) -> str:
        base_out = super().run()
        return self.store.save(base_out)

def get_runner(runner: ChildRunner) -> str:
    return runner.run()

def Depends(cb):
    return cb

def endpoint() -> object:
    return Depends(get_runner)
""",
            file_path="runner.py",
            repository_id="r1",
        ),
        parser.parse_source(
            """\
class CycleA(CycleB):
    pass

class CycleB(CycleA):
    def ping(self) -> None:
        self.ping()
""",
            file_path="cycles.py",
            repository_id="r1",
        ),
    ]

    resolved = DependencyResolver().resolve(parsed, repository_id="r1")
    graph = GraphBuilder().build(resolved)
    qname_by_id = {n.id: n.qualified_name for n in resolved.nodes}

    resolved_calls = {
        (qname_by_id[e.source_id], qname_by_id[e.target_id]): e.resolution_category
        for e in resolved.edges
        if e.relationship == RelationshipType.CALLS and e.resolution == ResolutionType.RESOLVED
    }

    assert resolved_calls[("runner.ChildRunner.run", "runner.BaseRunner.run")] == "super_call"
    assert resolved_calls[("runner.ChildRunner.run", "store.Store.save")] == "inferred_attr"
    assert resolved_calls[("runner.get_runner", "runner.ChildRunner.run")] == "inferred_type"
    assert resolved_calls[("runner.endpoint", "runner.get_runner")] == "callback_ref"

    # Stdlib json.dumps must be classified as stdlib, not unresolved_project
    json_edges = [e for e in resolved.edges if e.expression == "json.dumps"]
    assert len(json_edges) == 1
    assert json_edges[0].resolution_category == "stdlib"
    assert graph.has_edge(json_edges[0].source_id, json_edges[0].target_id)

