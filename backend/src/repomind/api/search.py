"""Graph RAG and FTS5 code search endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from repomind.api.deps import get_service
from repomind.contracts import SearchRequest, SearchResponse
from repomind.services import RepoMindService

router = APIRouter(prefix="/api", tags=["search"])


@router.post("/search", response_model=SearchResponse)
def search_code(
    payload: SearchRequest,
    service: RepoMindService = Depends(get_service),
) -> SearchResponse:
    """Search symbols and assemble a bounded Graph RAG EvidencePack."""
    return service.search_code(payload)
