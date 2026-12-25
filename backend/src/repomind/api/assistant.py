"""Repository AI Assistant, conversation persistence, retrieval, and health audit endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from repomind.api.deps import get_service
from repomind.contracts import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantConversationRecord,
    AssistantMessageRecord,
    AssistantRequest,
    AssistantResponse,
    AssistantRetrieveResponse,
    CreateConversationRequest,
    RenameConversationRequest,
    RepoHealthAudit,
)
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
    """Legacy single-turn endpoint answering project improvement, metrics, and audit questions."""
    return service.ask_assistant(payload)


@router.post("/assistant/retrieve", response_model=AssistantRetrieveResponse)
def retrieve_evidence(
    payload: AssistantChatRequest,
    service: RepoMindService = Depends(get_service),
) -> AssistantRetrieveResponse:
    """Run Phase 5 query classification, hybrid retrieval, and citation validation without Gemini."""
    return service.retrieve_assistant_evidence(payload)


@router.post("/assistant/chat", response_model=AssistantChatResponse)
def chat_assistant(
    payload: AssistantChatRequest,
    service: RepoMindService = Depends(get_service),
) -> AssistantChatResponse:
    """Execute full Phase 5 Graph RAG chat pipeline and persist messages per repository."""
    return service.chat_assistant(payload)


@router.get("/assistant/conversations", response_model=list[AssistantConversationRecord])
def list_conversations(
    repository_id: str = Query(..., min_length=1),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    service: RepoMindService = Depends(get_service),
) -> list[AssistantConversationRecord]:
    return service.list_conversations(repository_id, query=q, limit=limit)


@router.post("/assistant/conversations", response_model=AssistantConversationRecord, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: CreateConversationRequest,
    service: RepoMindService = Depends(get_service),
) -> AssistantConversationRecord:
    return service.create_conversation(payload.repository_id, title=payload.title)


@router.get("/assistant/conversations/{conversation_id}")
def get_conversation(
    conversation_id: str,
    repository_id: str = Query(..., min_length=1),
    service: RepoMindService = Depends(get_service),
) -> dict[str, object]:
    detail = service.get_conversation_detail(repository_id, conversation_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Conversation not found in this repository.")
    conv, messages = detail
    return {
        "conversation": conv.model_dump(mode="json"),
        "messages": [m.model_dump(mode="json") for m in messages],
    }


@router.patch("/assistant/conversations/{conversation_id}", response_model=AssistantConversationRecord)
def rename_conversation(
    conversation_id: str,
    payload: RenameConversationRequest,
    service: RepoMindService = Depends(get_service),
) -> AssistantConversationRecord:
    updated = service.rename_conversation(payload.repository_id, conversation_id, payload.title)
    if updated is None:
        raise HTTPException(status_code=404, detail="Conversation not found in this repository.")
    return updated


@router.delete("/assistant/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    repository_id: str = Query(..., min_length=1),
    service: RepoMindService = Depends(get_service),
) -> dict[str, bool]:
    deleted = service.delete_conversation(repository_id, conversation_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found in this repository.")
    return {"deleted": True}


@router.get("/assistant/conversations/{conversation_id}/evidence")
def get_conversation_evidence(
    conversation_id: str,
    repository_id: str = Query(..., min_length=1),
    service: RepoMindService = Depends(get_service),
) -> list[dict[str, object]]:
    detail = service.get_conversation_detail(repository_id, conversation_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Conversation not found in this repository.")
    _, messages = detail
    return [
        {
            "message_id": m.id,
            "citations": [c.model_dump(mode="json") for c in m.citations],
        }
        for m in messages
        if m.role == "assistant" and m.citations
    ]
