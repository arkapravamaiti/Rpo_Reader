"""Phase 6 Change Impact & Engineering Intelligence endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from repomind.api.deps import get_service
from repomind.contracts import RelationshipType
from repomind.graph.traversal import TraversalDirection
from repomind.impact.engine import render_markdown_report
from repomind.services import RepoMindService

router = APIRouter(prefix="/api/impact", tags=["impact"])


class Phase6ImpactRequest(BaseModel):
    repository_id: str = Field(..., min_length=1)
    input_mode: Literal["snapshot", "git_diff", "selection", "description"] = "selection"
    base_snapshot_id: str | None = None
    target_snapshot_id: str | None = None
    file_paths: list[str] = Field(default_factory=list)
    symbol_ids: list[str] = Field(default_factory=list)
    description: str | None = Field(default=None, max_length=2000)
    direction: TraversalDirection = "incoming"
    max_depth: int = Field(default=3, ge=1, le=8)
    relationship_types: list[RelationshipType] | None = None
    max_nodes: int = Field(default=200, ge=10, le=500)
    include_ai_explanation: bool = False
    persist: bool = True


@router.post("/analyze")
def analyze_impact(
    payload: Phase6ImpactRequest,
    service: RepoMindService = Depends(get_service),
) -> dict[str, object]:
    """Run deterministic Phase 6 change impact analysis across snapshots, git diff, selection, or proposed change."""
    return service.run_phase6_impact_analysis(
        repository_id=payload.repository_id,
        input_mode=payload.input_mode,
        base_snapshot_id=payload.base_snapshot_id,
        target_snapshot_id=payload.target_snapshot_id,
        file_paths=payload.file_paths,
        symbol_ids=payload.symbol_ids,
        description=payload.description,
        direction=payload.direction,
        max_depth=payload.max_depth,
        relationship_types=payload.relationship_types,
        max_nodes=payload.max_nodes,
        include_ai_explanation=payload.include_ai_explanation,
        persist=payload.persist,
    )


@router.get("/history")
def list_impact_history(
    repository_id: str = Query(..., min_length=1),
    limit: int = Query(default=30, ge=1, le=100),
    service: RepoMindService = Depends(get_service),
) -> list[dict[str, object]]:
    return service.list_impact_analyses(repository_id, limit=limit)


@router.get("/{analysis_id}")
def get_impact_report(
    analysis_id: str,
    repository_id: str = Query(..., min_length=1),
    service: RepoMindService = Depends(get_service),
) -> dict[str, object]:
    report = service.get_impact_analysis_report(repository_id, analysis_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Impact analysis not found in this repository.")
    return report


@router.get("/{analysis_id}/report", response_class=PlainTextResponse)
def export_impact_markdown(
    analysis_id: str,
    repository_id: str = Query(..., min_length=1),
    service: RepoMindService = Depends(get_service),
) -> str:
    report = service.get_impact_analysis_report(repository_id, analysis_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Impact analysis not found in this repository.")
    return render_markdown_report(report)
