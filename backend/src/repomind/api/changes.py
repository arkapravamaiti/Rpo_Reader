"""Change history endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from repomind.contracts import ChangeContextResponse, ChangeEventRecord, SyncResult
from repomind.services import RepoMindService

router = APIRouter(prefix="/api/repositories", tags=["changes"])


def get_service(request: Request) -> RepoMindService:
    """Resolve the shared RepoMindService stored on FastAPI app state."""
    return request.app.state.service


@router.get("/{repository_id}/changes", response_model=list[ChangeEventRecord])
def get_change_history(
    repository_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    service: RepoMindService = Depends(get_service),
) -> list[ChangeEventRecord]:
    """Return recorded change intelligence events for a repository."""
    return service.get_change_history(repository_id, limit=limit)


@router.post("/{repository_id}/sync", response_model=SyncResult)
def sync_repository_changes(
    repository_id: str,
    force: bool = Query(default=False),
    service: RepoMindService = Depends(get_service),
) -> SyncResult:
    """Trigger incremental change detection and atomic graph synchronization."""
    return service.sync_repository_changes(repository_id, force=force)


@router.get("/{repository_id}/change-context", response_model=ChangeContextResponse)
def get_change_context(
    repository_id: str,
    base_ref: str | None = Query(default=None),
    service: RepoMindService = Depends(get_service),
) -> ChangeContextResponse:
    """Return changed symbols, impacted callers, and related tests."""
    return service.get_change_context(repository_id, base_ref=base_ref)
