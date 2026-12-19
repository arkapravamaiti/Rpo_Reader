"""Repository registration, indexing, status, and file tree endpoints."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, status

from repomind.contracts import (
    IndexJobRecord,
    IndexStatus,
    IndexStatusResponse,
    RegisterRepositoryRequest,
    RepositoryOverview,
    RepositoryRecord,
    SuggestionItem,
    SymbolSummaryItem,
    SymbolType,
    TreeNode,
    utc_now,
)
from repomind.exceptions import InvalidRepositoryPathError
from repomind.services import RepoMindService

router = APIRouter(prefix="/api/repositories", tags=["repositories"])


def get_service(request: Request) -> RepoMindService:
    """Resolve the shared RepoMindService stored on FastAPI app state."""
    return request.app.state.service


@router.post("", response_model=RepositoryRecord, status_code=status.HTTP_201_CREATED)
def register_repository(
    payload: RegisterRepositoryRequest,
    service: RepoMindService = Depends(get_service),
) -> RepositoryRecord:
    """Register a local repository path or clone an HTTPS GitHub repository URL."""
    github_url = payload.github_url.strip() if payload.github_url else None
    local_path = payload.path.strip() if payload.path else None

    if not github_url and local_path and local_path.startswith(("https://", "http://")):
        github_url = local_path
        local_path = None

    if github_url:
        return service.register_github_repository(github_url, name=payload.name)
    if local_path:
        return service.register_local_repository(local_path, name=payload.name)
    raise InvalidRepositoryPathError("Provide either a local 'path' or a 'github_url'.")


@router.get("", response_model=list[RepositoryRecord])
def list_repositories(
    service: RepoMindService = Depends(get_service),
) -> list[RepositoryRecord]:
    """List all registered repositories."""
    return service.list_repositories()


@router.get("/{repository_id}", response_model=RepositoryOverview)
def get_repository_details(
    repository_id: str,
    service: RepoMindService = Depends(get_service),
) -> RepositoryOverview:
    """Return repository metadata, active snapshot, and architecture summary."""
    return service.get_repository_overview(repository_id)


@router.post("/{repository_id}/index", response_model=IndexJobRecord, status_code=status.HTTP_202_ACCEPTED)
def start_indexing(
    repository_id: str,
    background_tasks: BackgroundTasks,
    force: bool = Query(default=False),
    sync: bool = Query(default=False),
    service: RepoMindService = Depends(get_service),
) -> IndexJobRecord:
    """Trigger repository indexing in the background (or synchronously when sync=true)."""
    repo = service.get_repository(repository_id)
    if sync:
        return service.index_repository(repository_id, force=force)

    background_tasks.add_task(service.index_repository, repository_id, force=force)
    return IndexJobRecord(
        id="queued",
        repository_id=repo.id,
        snapshot_id=repo.active_snapshot_id,
        status=IndexStatus.INDEXING,
        started_at=utc_now(),
    )


@router.get("/{repository_id}/status", response_model=IndexStatusResponse)
def get_index_status(
    repository_id: str,
    service: RepoMindService = Depends(get_service),
) -> IndexStatusResponse:
    """Return active snapshot, index freshness status, and latest job state."""
    return service.get_index_status(repository_id)


@router.get("/{repository_id}/tree", response_model=list[TreeNode])
def get_file_tree(
    repository_id: str,
    service: RepoMindService = Depends(get_service),
) -> list[TreeNode]:
    """Return hierarchical repository file tree."""
    return service.get_file_tree(repository_id)


@router.get("/{repository_id}/symbols", response_model=list[SymbolSummaryItem])
def list_symbols(
    repository_id: str,
    q: str | None = Query(default=None),
    symbol_type: SymbolType | None = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2000),
    service: RepoMindService = Depends(get_service),
) -> list[SymbolSummaryItem]:
    """List extracted functions, classes, and methods with caller/callee counts."""
    return service.list_repository_symbols(
        repository_id,
        query=q,
        symbol_type=symbol_type,
        limit=limit,
    )


@router.get("/{repository_id}/suggestions", response_model=list[SuggestionItem])
def get_suggestions(
    repository_id: str,
    service: RepoMindService = Depends(get_service),
) -> list[SuggestionItem]:
    """Return codebase-aware starter queries and high-impact function suggestions."""
    return service.get_repository_suggestions(repository_id)
