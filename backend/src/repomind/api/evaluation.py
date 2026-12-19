"""Evaluation runs and benchmark trigger endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from repomind.contracts import EvaluationRunRecord
from repomind.evaluation.benchmark import BenchmarkRunner
from repomind.services import RepoMindService
from repomind.storage.database import DatabaseManager

router = APIRouter(prefix="/api/evaluation", tags=["evaluation"])


class RunEvaluationRequest(BaseModel):
    """Request payload for running a benchmark evaluation against a repository."""

    repository_id: str


def get_service(request: Request) -> RepoMindService:
    """Resolve the shared RepoMindService stored on FastAPI app state."""
    return request.app.state.service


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
