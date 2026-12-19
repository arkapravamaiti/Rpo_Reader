"""Architecture graph, symbol dependencies, impact analysis, execution paths, and source endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from repomind.api.deps import get_service

from repomind.contracts import (
    CircularDependencyItem,
    ExecutionPathResult,
    GraphNode,
    ImpactAnalysisResult,
    ModuleDetailsResponse,
    RelationshipType,
    SerializedGraph,
    SourceSnippetResponse,
    SymbolDependenciesResponse,
    SymbolDetailsResponse,
)
from repomind.exceptions import SymbolNotFoundError
from repomind.graph.traversal import TraversalDirection
from repomind.services import RepoMindService

router = APIRouter(prefix="/api", tags=["graph"])


def _resolve_repo_for_symbol(
    service: RepoMindService,
    symbol_id: str,
    repository_id: str | None,
) -> str:
    if repository_id:
        return repository_id
    found = service.find_repository_for_symbol(symbol_id)
    if found is None:
        raise SymbolNotFoundError(
            f"Symbol '{symbol_id}' was not found in any indexed repository.",
            details={"symbol_id": symbol_id},
        )
    return found


@router.get("/repositories/{repository_id}/graph", response_model=SerializedGraph)
def get_repository_graph(
    repository_id: str,
    view: str = Query(default="architecture", pattern="^(architecture|full)$"),
    relationship_types: list[RelationshipType] | None = Query(default=None),
    include_unresolved: bool = Query(default=False),
    include_external: bool = Query(default=False),
    max_nodes: int = Query(default=250, ge=1, le=2000),
    service: RepoMindService = Depends(get_service),
) -> SerializedGraph:
    """Return module architecture graph or a bounded relationship-filtered graph snapshot."""
    if view == "architecture":
        return service.get_architecture_graph(
            repository_id,
            include_external=include_external,
        )
    return service.get_graph_snapshot(
        repository_id,
        relationship_types=relationship_types,
        include_unresolved=include_unresolved,
        max_nodes=max_nodes,
    )


@router.get("/repositories/{repository_id}/paths", response_model=ExecutionPathResult)
def get_execution_path(
    repository_id: str,
    start: str = Query(..., min_length=1),
    target: str = Query(..., min_length=1),
    max_depth: int = Query(default=8, ge=1, le=20),
    service: RepoMindService = Depends(get_service),
) -> ExecutionPathResult:
    """Return directed CALLS paths between two symbols."""
    return service.get_execution_path(repository_id, start, target, max_depth=max_depth)


@router.get("/repositories/{repository_id}/cycles", response_model=list[CircularDependencyItem])
def get_circular_dependencies(
    repository_id: str,
    service: RepoMindService = Depends(get_service),
) -> list[CircularDependencyItem]:
    """Detect module import, package dependency, and class inheritance cycles."""
    return service.get_circular_dependencies(repository_id)


@router.get("/repositories/{repository_id}/module-details", response_model=ModuleDetailsResponse)
def get_module_details(
    repository_id: str,
    module_id: str = Query(..., min_length=1),
    service: RepoMindService = Depends(get_service),
) -> ModuleDetailsResponse:
    """Return symbols and cross-module connections for a selected module node."""
    return service.get_module_details(repository_id, module_id)


@router.get("/repositories/{repository_id}/source", response_model=SourceSnippetResponse)
def get_source_snippet(
    repository_id: str,
    file_path: str = Query(..., min_length=1),
    start_line: int = Query(default=1, ge=1),
    end_line: int | None = Query(default=None, ge=1),
    service: RepoMindService = Depends(get_service),
) -> SourceSnippetResponse:
    """Read source lines safely from a registered repository."""
    return service.get_source_snippet(
        repository_id,
        file_path,
        start_line=start_line,
        end_line=end_line,
    )


@router.get("/symbols/{symbol_id}", response_model=SymbolDetailsResponse)
def get_symbol_details(
    symbol_id: str,
    repository_id: str | None = Query(default=None),
    service: RepoMindService = Depends(get_service),
) -> SymbolDetailsResponse:
    """Return symbol metadata and source lines."""
    repo_id = _resolve_repo_for_symbol(service, symbol_id, repository_id)
    return service.get_symbol_details(repo_id, symbol_id)


@router.get("/symbols/{symbol_id}/dependencies", response_model=SymbolDependenciesResponse)
def get_symbol_dependencies(
    symbol_id: str,
    repository_id: str | None = Query(default=None),
    direction: TraversalDirection = Query(default="both"),
    relationship_types: list[RelationshipType] = Query(default=[RelationshipType.CALLS]),
    service: RepoMindService = Depends(get_service),
) -> SymbolDependenciesResponse:
    """Return direct incoming and outgoing dependencies for a symbol."""
    repo_id = _resolve_repo_for_symbol(service, symbol_id, repository_id)
    return service.get_symbol_dependencies(
        repo_id,
        symbol_id,
        direction=direction,
        relationship_types=relationship_types,
    )


@router.get("/symbols/{symbol_id}/impact", response_model=ImpactAnalysisResult)
def get_symbol_impact(
    symbol_id: str,
    repository_id: str | None = Query(default=None),
    max_depth: int = Query(default=3, ge=1, le=8),
    direction: TraversalDirection = Query(default="both"),
    relationship_types: list[RelationshipType] = Query(default=[RelationshipType.CALLS]),
    service: RepoMindService = Depends(get_service),
) -> ImpactAnalysisResult:
    """Return Level 1-N impact graph and related tests for a symbol."""
    repo_id = _resolve_repo_for_symbol(service, symbol_id, repository_id)
    return service.get_impact_analysis(
        repo_id,
        symbol_id,
        max_depth=max_depth,
        direction=direction,
        relationship_types=relationship_types,
    )


@router.get("/symbols/{symbol_id}/tests", response_model=list[GraphNode])
def get_symbol_tests(
    symbol_id: str,
    repository_id: str | None = Query(default=None),
    service: RepoMindService = Depends(get_service),
) -> list[GraphNode]:
    """Return related test functions for a symbol."""
    repo_id = _resolve_repo_for_symbol(service, symbol_id, repository_id)
    return service.get_related_tests(repo_id, symbol_id)
