"""Evaluation runs and benchmark trigger endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from repomind.api.deps import get_service
from repomind.contracts import EvaluationRunRecord
from repomind.evaluation.benchmark import BenchmarkRunner
from repomind.services import RepoMindService
from repomind.storage.database import DatabaseManager

router = APIRouter(prefix="/api/evaluation", tags=["evaluation"])


class RunEvaluationRequest(BaseModel):
    """Request payload for running a benchmark evaluation against a repository."""

    repository_id: str


@router.get("/runs", response_model=list[EvaluationRunRecord])
def list_evaluation_runs(
    repository_id: str | None = Query(default=None),
    service: RepoMindService = Depends(get_service),
) -> list[EvaluationRunRecord]:
    """List persisted evaluation benchmark runs."""
    return service.list_evaluation_runs(repository_id=repository_id)


@router.post("/run", response_model=EvaluationRunRecord)
def run_evaluation(
    payload: RunEvaluationRequest,
    service: RepoMindService = Depends(get_service),
) -> EvaluationRunRecord:
    """Execute the deterministic benchmark suite against the active repository snapshot."""
    overview = service.get_repository_overview(payload.repository_id)
    runner = BenchmarkRunner(service)
    report = runner.run(payload.repository_id, persist=False)

    metrics = {
        "file_count": overview.file_count,
        "python_file_count": overview.python_file_count,
        "parse_error_count": overview.parse_error_count,
        "symbol_counts": overview.symbol_counts,
        "edge_counts": overview.edge_counts,
        "unresolved_edge_count": overview.unresolved_edge_count,
        "graph_metrics": report.graph_metrics.model_dump(mode="json"),
        "retrieval_metrics": report.retrieval_metrics.model_dump(mode="json"),
        "citation_metrics": report.citation_metrics.model_dump(mode="json"),
        "operational_metrics": report.operational_metrics.model_dump(mode="json"),
    }

    db = DatabaseManager(service.settings.get_repository_db_path(payload.repository_id))
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO evaluation_runs (id, repository_id, snapshot_id, metrics_payload, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                report.run_id,
                payload.repository_id,
                report.snapshot_id,
                json.dumps(metrics),
                report.created_at.isoformat(),
            ),
        )

    return EvaluationRunRecord(
        id=report.run_id,
        repository_id=payload.repository_id,
        snapshot_id=report.snapshot_id,
        metrics=metrics,
        created_at=report.created_at,
    )


# === PHASE 7: TESTING LAB DATASETS, METRICS, REGRESSION COMPARISON & HUMAN REVIEWS ===

import csv
import io
from fastapi import HTTPException
from fastapi.responses import PlainTextResponse
from repomind.evaluation.lab import compare_lab_runs, run_lab_evaluation
from repomind.storage.eval_store import EvalLabStore


class CreateDatasetRequest(BaseModel):
    repository_id: str
    name: str
    description: str = ""
    tags: list[str] = []


class AddCaseRequest(BaseModel):
    repository_id: str
    question: str
    expected_files: list[str] = []
    expected_symbols: list[str] = []
    category: str = "SYMBOL_SEARCH"
    difficulty: str = "medium"
    tags: list[str] = []


class ImportDatasetRequest(BaseModel):
    repository_id: str
    name: str
    format: str = "json"  # "json" | "csv"
    content: str


class RunLabRequest(BaseModel):
    repository_id: str
    dataset_id: str
    k: int = 5
    token_budget: int = 4000


class HumanReviewRequest(BaseModel):
    repository_id: str
    run_id: str
    case_id: str
    verdict: str  # "correct" | "incorrect" | "partial"
    evidence_relevant: bool = True
    citation_supported: bool = True
    failure_category: str | None = None
    comment: str = ""


def _eval_store(service: RepoMindService, repository_id: str) -> EvalLabStore:
    service.get_repository(repository_id)
    return EvalLabStore(DatabaseManager(service.settings.get_repository_db_path(repository_id)))


@router.get("/datasets")
def list_datasets(repository_id: str = Query(...), service: RepoMindService = Depends(get_service)):
    return _eval_store(service, repository_id).list_datasets(repository_id)


@router.post("/datasets", status_code=201)
def create_dataset(payload: CreateDatasetRequest, service: RepoMindService = Depends(get_service)):
    return _eval_store(service, payload.repository_id).create_dataset(
        payload.repository_id, name=payload.name, description=payload.description, tags=payload.tags
    )


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: str, repository_id: str = Query(...), service: RepoMindService = Depends(get_service)):
    ds = _eval_store(service, repository_id).get_dataset(repository_id, dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="Dataset not found in this repository.")
    return ds


@router.delete("/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, repository_id: str = Query(...), service: RepoMindService = Depends(get_service)):
    ok = _eval_store(service, repository_id).delete_dataset(repository_id, dataset_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Dataset not found in this repository.")
    return {"deleted": True}


@router.post("/datasets/{dataset_id}/cases", status_code=201)
def add_dataset_case(dataset_id: str, payload: AddCaseRequest, service: RepoMindService = Depends(get_service)):
    try:
        case = _eval_store(service, payload.repository_id).add_case(
            payload.repository_id,
            dataset_id,
            question=payload.question,
            expected_files=payload.expected_files,
            expected_symbols=payload.expected_symbols,
            category=payload.category,
            difficulty=payload.difficulty,
            tags=payload.tags,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if case is None:
        raise HTTPException(status_code=404, detail="Dataset not found in this repository.")
    return case


@router.post("/datasets/import", status_code=201)
def import_dataset(payload: ImportDatasetRequest, service: RepoMindService = Depends(get_service)):
    if len(payload.content) > 1_048_576:
        raise HTTPException(status_code=413, detail="Imported dataset exceeds 1 MiB limit.")
    store = _eval_store(service, payload.repository_id)
    ds = store.create_dataset(payload.repository_id, name=payload.name, description="Imported dataset")
    added = 0
    skipped = 0
    try:
        if payload.format.lower() == "csv":
            reader = csv.DictReader(io.StringIO(payload.content))
            items = [
                {
                    "question": row.get("question", ""),
                    "expected_files": [x.strip() for x in (row.get("expected_files", "")).split(";") if x.strip()],
                    "expected_symbols": [x.strip() for x in (row.get("expected_symbols", "")).split(";") if x.strip()],
                    "category": row.get("category") or "SYMBOL_SEARCH",
                    "difficulty": row.get("difficulty") or "medium",
                }
                for row in reader
            ]
        else:
            parsed = json.loads(payload.content)
            items = parsed.get("cases", parsed) if isinstance(parsed, dict) else parsed
            if not isinstance(items, list):
                raise ValueError("JSON dataset must be a list or an object with a 'cases' list.")
    except Exception as exc:
        store.delete_dataset(payload.repository_id, ds["id"])
        raise HTTPException(status_code=400, detail=f"Invalid dataset format: {exc}") from exc

    for item in items[:500]:
        q = str(item.get("question", "")).strip()
        if not q:
            skipped += 1
            continue
        try:
            store.add_case(
                payload.repository_id,
                ds["id"],
                question=q,
                expected_files=list(item.get("expected_files") or []),
                expected_symbols=list(item.get("expected_symbols") or []),
                category=str(item.get("category") or "SYMBOL_SEARCH"),
                difficulty=str(item.get("difficulty") or "medium"),
            )
            added += 1
        except ValueError:
            skipped += 1
    return {"dataset": store.get_dataset(payload.repository_id, ds["id"]), "added": added, "skipped": skipped}


@router.get("/datasets/{dataset_id}/export", response_class=PlainTextResponse)
def export_dataset(
    dataset_id: str,
    repository_id: str = Query(...),
    format: str = Query(default="json", pattern="^(json|csv)$"),
    service: RepoMindService = Depends(get_service),
):
    ds = _eval_store(service, repository_id).get_dataset(repository_id, dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="Dataset not found in this repository.")
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["question", "expected_files", "expected_symbols", "category", "difficulty"])
        for c in ds["cases"]:
            writer.writerow([
                c["question"],
                ";".join(c["expected_files"]),
                ";".join(c["expected_symbols"]),
                c["category"],
                c["difficulty"],
            ])
        return buf.getvalue()
    return json.dumps(ds, indent=2)


@router.post("/lab/run")
def run_lab(payload: RunLabRequest, service: RepoMindService = Depends(get_service)):
    store = _eval_store(service, payload.repository_id)
    ds = store.get_dataset(payload.repository_id, payload.dataset_id)
    if ds is None:
        raise HTTPException(status_code=404, detail="Dataset not found in this repository.")
    k = max(1, min(payload.k, 20))
    run = run_lab_evaluation(service, payload.repository_id, ds, k=k, token_budget=payload.token_budget)
    store.save_run(run)
    return run


@router.get("/lab/runs")
def list_lab_runs(repository_id: str = Query(...), limit: int = Query(default=30, ge=1, le=100), service: RepoMindService = Depends(get_service)):
    return _eval_store(service, repository_id).list_runs(repository_id, limit=limit)


@router.get("/lab/runs/compare")
def compare_runs(
    repository_id: str = Query(...),
    run_a: str = Query(...),
    run_b: str = Query(...),
    service: RepoMindService = Depends(get_service),
):
    store = _eval_store(service, repository_id)
    a = store.get_run(repository_id, run_a)
    b = store.get_run(repository_id, run_b)
    if a is None or b is None:
        raise HTTPException(status_code=404, detail="One or both evaluation runs were not found in this repository.")
    return compare_lab_runs(a, b)


@router.get("/lab/runs/{run_id}")
def get_lab_run(run_id: str, repository_id: str = Query(...), service: RepoMindService = Depends(get_service)):
    run = _eval_store(service, repository_id).get_run(repository_id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Evaluation run not found in this repository.")
    return run


@router.post("/reviews", status_code=201)
def create_review(payload: HumanReviewRequest, service: RepoMindService = Depends(get_service)):
    if payload.verdict not in ("correct", "incorrect", "partial"):
        raise HTTPException(status_code=400, detail="Verdict must be 'correct', 'incorrect', or 'partial'.")
    return _eval_store(service, payload.repository_id).save_review(
        payload.repository_id,
        run_id=payload.run_id,
        case_id=payload.case_id,
        verdict=payload.verdict,
        evidence_relevant=payload.evidence_relevant,
        citation_supported=payload.citation_supported,
        failure_category=payload.failure_category,
        comment=payload.comment,
    )


@router.get("/reviews")
def list_reviews(
    repository_id: str = Query(...),
    run_id: str | None = Query(default=None),
    service: RepoMindService = Depends(get_service),
):
    return _eval_store(service, repository_id).list_reviews(repository_id, run_id=run_id)
