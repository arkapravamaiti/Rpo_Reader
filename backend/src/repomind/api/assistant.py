"""Repository AI Assistant and health audit endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from repomind.api.deps import get_service
from repomind.contracts import AssistantRequest, AssistantResponse, RepoHealthAudit
from repomind.services import RepoMindService

router = APIRouter(prefix="/api", tags=["assistant"])


@router.get("/repositories/{repository_id}/audit", response_model=RepoHealthAudit)
def get_repository_audit(
    repository_id: str,
    service: RepoMindService = Depends(get_service),
) -> RepoHealthAudit:
    """Return deterministic unused-code, test-gap, complexity, and metric diagnostics."""
    return service.get_repo_audit(repository_id)


@router.post("/assistant/ask", response_model=AssistantResponse)
def ask_assistant(
    payload: AssistantRequest,
    service: RepoMindService = Depends(get_service),
) -> AssistantResponse:
    """Answer questions about project improvements, metrics, and unused code."""
    return service.ask_assistant(payload)
