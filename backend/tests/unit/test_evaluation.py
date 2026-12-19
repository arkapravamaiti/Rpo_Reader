"""Phase 10 tests for deterministic dataset generation, metrics, persistence, and error detection."""

from __future__ import annotations

from pathlib import Path

from repomind.config import get_settings
from repomind.evaluation.benchmark import BenchmarkRunner
from repomind.evaluation.citation_metrics import compute_citation_accuracy
from repomind.evaluation.dataset_generator import DeterministicDatasetGenerator
from repomind.evaluation.ground_truth import (
    CitationExpectation,
    DatasetType,
    EvaluationCase,
    GroundTruthDataset,
    load_cases_from_db,
)
from repomind.services import RepoMindService
from repomind.storage.database import DatabaseManager
from repomind.storage.graph_store import GraphStore


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_benchmark_runner_and_error_detection(tmp_path: Path) -> None:
    repo_dir = tmp_path / "eval_repo"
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

    settings = get_settings(data_dir=tmp_path / "data")
    service = RepoMindService(settings)
    repo = service.register_local_repository(repo_dir)
    service.index_repository(repo.id)

    db = DatabaseManager(settings.get_repository_db_path(repo.id))
    _, resolved = GraphStore(db).load_resolved_graph(repo.id)

    dataset = DeterministicDatasetGenerator().generate_from_graph(resolved)
    assert len(dataset.cases) >= 2

    # Save and reload JSON dataset
    ds_path = tmp_path / "dataset.json"
    dataset.save_json(ds_path)
    reloaded = GroundTruthDataset.load_json(ds_path)
    assert reloaded.cases == dataset.cases

    runner = BenchmarkRunner(service)
    report = runner.run(repo.id, dataset=reloaded, persist=True)

    assert report.graph_metrics.edge_precision == 1.0
    assert report.graph_metrics.edge_recall == 1.0
    assert report.retrieval_metrics.recall_at_5 == 1.0
    assert report.retrieval_metrics.mrr == 1.0
    assert report.citation_metrics.citation_accuracy == 1.0
    assert report.citation_metrics.valid_reference_rate == 1.0
    assert "Edge Precision" in report.to_markdown()

    # Verify SQLite persistence of cases and evaluation_runs
    stored_cases = load_cases_from_db(db, repo.id)
    assert len(stored_cases) == len(reloaded.cases)
    runs = service.list_evaluation_runs(repo.id)
    assert len(runs) == 1
    assert runs[0].id == report.run_id

    # Validation Gate: Intentionally introduce missing edge & wrong citation line
    corrupted_dataset = GroundTruthDataset(
        name="corrupted-check",
        repository_id=repo.id,
        cases=[
            EvaluationCase(
                id="err-001",
                dataset_type=DatasetType.DETERMINISTIC,
                question="Which functions call billing.calculator.calculate_total?",
                root_symbol="billing.calculator.calculate_total",
                expected_symbols=["billing.calculator.calculate_total"],
                expected_edges=[
                    ("billing.service.create_invoice", "billing.calculator.calculate_total", "CALLS"),
                    ("billing.missing.ghost_caller", "billing.calculator.calculate_total", "CALLS"),
                ],
                expected_citations=[
                    CitationExpectation(file_path="billing/service.py", line=999),
                ],
            )
        ],
    )
    corrupted_report = runner.run(repo.id, dataset=corrupted_dataset, persist=False)
    assert corrupted_report.graph_metrics.edge_recall < 1.0
    assert corrupted_report.citation_metrics.citation_accuracy == 0.0

    # Direct citation validity check catches out-of-bounds line numbers
    bad_cit = compute_citation_accuracy(
        repo_root=repo_dir,
        case_citations=[([], [CitationExpectation(file_path="billing/service.py", line=999)])],
    )
    assert bad_cit.citation_accuracy == 0.0
